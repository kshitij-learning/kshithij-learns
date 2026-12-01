# B30 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.16. Brick definition: §15.5, Milestone 2.
Exit criterion: **p95 < 100 ms under a load test**, with all three card types, the correct-answer path, isolation between students and a chapter test drawn from covered questions only.

**Result: met.** `demo.txt` runs the built image against a real Postgres, with the fixture loaded and pinned.

1. **Every card type:** wrong answers return a `misconception` card (FIX_Q01 B), an `execution_slip` card (FIX_Q01 D) and a `concept_fallback` card (FIX_Q02 D, `unmapped_option`). Each card's provenance reads "fixture, checked by the project owner".
2. **The right-answer path:** a right answer returns no card and the key `A`.
3. **Numeric answers:** `5.0` is marked right against the key `5`. A wrong value, `4`, gets the numeric fallback card.
4. **No key before marking:** the served question carries only id, concept, type, text and options.
5. **Reports:** `GET /v1/reports/{id}` returns exactly what the answer returned. Student B gets 404 for student A's answer.
6. **Idempotency:** a repeated `Idempotency-Key` replays the same answer, and a missing key gets 422.
7. **Chapter test:**
   - **Start:** a five-question test is drawn at random.
   - **While open:** answers show no mark or card. A report gets 409 `test_not_finished`, and student B gets 404 for the test.
   - **Finish:** it reveals the score (2 of 3 answered right) and every card.
   - **After finish:** an answer gets 409 `test_finished`.
8. **The database keeps students apart:** as `student_api_role` in psql, student A sees 10 answers and 1 test, and student B sees 0 and 0.
9. **The exit, under load:** 20 students for 2 minutes, at 184 requests a second, with 0 errors. Server time comes from `Server-Timing`.

| Endpoint | Requests | Server p50 | **Server p95** | Server p99 | Client p95 | Budget (§4.2) |
|---|---|---|---|---|---|---|
| `GET /v1/practice/next` | 12,656 | 3.1 ms | **12.4 ms** | 26.7 ms | 18.2 ms | 100 ms |
| `POST /v1/answers` | 6,352 | 5.6 ms | **20.2 ms** | 45.6 ms | 24.9 ms | 150 ms |
| `GET /v1/reports/{id}` | 2,109 | 3.1 ms | **12.8 ms** | 37.2 ms | 19.2 ms | 100 ms |

These figures are from a laptop (Colima, a single uvicorn process, Postgres in a container). Decision 6 makes this the gate. The dev run is reported after merge and does not gate.

Offline: 563 tests pass (32 new since B29) at 99.0% coverage. ruff and mypy --strict are clean. No LLM call is involved.

## What was built

| Part | File | Behaviour |
|---|---|---|
| Migration 0014 | `db/sql/0014_practice.sql` | `studio_api_role` joins `student_api_role`, which may read the five content tables.<br>`chapter_tests` and `chapter_test_questions` get row-level security: a student reads and adds only their own, and may change only `finished_at`.<br>`student_answers` gains `numeric_answer`, `content_version`, `card_id` and `chapter_test_id`, with one answer per test question.<br>A trigger refuses an answer to a finished test, to another student's test, or for a question outside the test. Reversible |
| Runtime transaction | `kernel/db.py` | `runtime_transaction` is the student transaction plus `SET LOCAL ROLE student_api_role` (decision 1) |
| Content cache | `practice/content.py` | A question's options and cards in one version are read once, then kept in process, keyed by version. `covered` is decided in one place (decision 4). A chapter's covered questions come from one recursive query over the concept graph |
| Marking | `practice/marking.py` | A label picks the option. A numeric answer compares as an exact decimal (decision 5). A wrong answer always takes its card |
| Student rows | `practice/store.py` | Answers, the last practice time per question, chapter tests and finishing |
| API | `practice/api.py`, `practice/chapter_tests.py`, `practice/models.py` | **Practice and reports:** `GET /v1/practice/next`, `POST /v1/answers` (Idempotency-Key required) and `GET /v1/reports/{answer_id}`.<br>**Chapter tests:** `POST /v1/chapter-tests`, `GET /v1/chapter-tests/{id}` and `POST …/finish`.<br>**Access:** students only. Every response names `X-Content-Version`. |
| Timing and spans | `kernel/timing.py`, `practice/api.py` | `Server-Timing: app;dur=…` on every response. Spans carry `kshitij.card_id`, `kshitij.card_type` and `kshitij.content_cache_hit` (§15.9) |
| Demo students | `db/demo_seed.py` | `python -m kshitij.db.demo_seed student <auth_uid>` creates a profile and the `student` role. It runs in dev and staging only (decision 2) |
| Smoke | `ops/smoke.py` | Where content is pinned, it fetches a question and tries every option. Each wrong answer must get a card, and the right one none. The report must match |
| Load test | `tools/loadtest.py` | Simulated students repeat a mix of 6 fetches, 3 answers and 1 report. It reports server and client p50, p95 and p99, and fails over budget or on any error |
| Dev pin | `infra/dev/run.tf`, `variables.tf` | `KSHITIJ_CONTENT_VERSION` is set on the API only (variable `content_version`) |

## Tests

- **Cards:**
  - **Each type:** each card type comes back for its option, equal to the stored card. The answer row records the card, version and misconception.
  - **Right and numeric answers:** a right option gets no card; numeric `5.0` is right and `4` gets the numeric card.
- **Answer shape:** an option on a numeric question, a number on a multiple-choice question, both or neither, label `E`, `1e5` and an unknown question are each refused.
- **No key:** the served question has exactly five fields and no "correct" or "misconception" anywhere.
- **Practice order:**
  - **First pass:** all 10 questions come once, unseen first.
  - **After that:** the one practised longest ago comes next.
  - **Per student:** another student starts from the beginning.
- **Reports and idempotency:** a report reads back for its owner and is 404 for anyone else. A repeated key replays the same answer and writes one row. The same key with another body gets 409, and a missing key gets 422.
- **Chapter test:**
  - **While open:** marks are withheld, a report gets 409, a repeat answer 409, and a question outside the test 422.
  - **Finish:** it reveals the result and every card, and finishing twice changes nothing.
  - **After finish:** a late answer gets 409.
  - **Starting:** start is idempotent. An empty chapter gets 422 and an unknown one 404.
- **Coverage:** a version missing one card for FIX_Q01 leaves FIX_Q01 out of the test, which gets 9 questions, and refuses an answer to it. Unit cases cover the coverage rule.
- **Isolation, enforced by the database:**
  - **Visibility:** as `student_api_role`, student B counts 0 of A's answers, tests and test questions.
  - **Writes:** B cannot insert an answer in A's name, nor change a test's chapter.
  - **Grants:** the role cannot read `misconceptions`.
- **Isolation through the API:** B gets 404 for A's test, its finish, and answering into it.
- **Who may practise:** faculty gets 403, a student without a profile 403 `no_student_profile`, and no token 401. Nothing is served without a pinned version (503 `no_content`).
- **Telemetry:** the headers are present. The span records the card and cache hit (first miss, then hit).
- **Smoke and seed:**
  - **Practice loop:** it passes against the real app with content pinned.
  - **Failures:** it fails on a right answer with a card, on no right option, and on a report that differs.
  - **Demo students:** seeded once, and refused in prod.
- **Load test:** checked against a fake API: the mix, the warm-up cut, failures and percentiles.
- **Migrations:** 0014 is reversible and re-applies to the same schema. There are four tables with row-level security and nine policies.
- **Unload:** removes the fixture's chapter tests and answers.

## Found and fixed while building

1. **`fixture unload` would have failed once a chapter test existed:** the tests reference fixture questions and the fixture version. Unload now removes fixture chapter tests, with their questions, after the answers and before the cards.

## What was not built, and why

- **Gap profile update and probe answers:** B31. The answer transaction is where its update will go.
- **Player, report card screen and chapter test UI:** B42.
- **`/v1/demo/seed|reset`:** B45. Students are seeded by the admin job for now.
- **`GET /v1/practice/papers/{id}` (the full past-paper mock):** deferred with the mock (§3).
- **A separate runtime service and login:** with the runtime, chat and studio split.

## Deviations from the baseline

- **§12 gains three chapter-test endpoints** (v0.16).
- **§4.2's "min instances ≥ 1" is not applied in dev** (your least-expensive choice). The first request after idle in dev pays a cold start; the exit is measured locally (decision 6).
- **A chapter test answers against the version it was drawn from**, even if the pinned version changes later, so an open test never loses its cards.

## Dependencies added

None. The load test uses `httpx`, already a dev dependency.

## Dev rollout (decision 7), after merge

The CI deploy runs migration 0014. Its smoke test skips the practice loop while no content is pinned. Then, as the owner:

1. **Load the fixture:** `kshitij-db-admin` with `kshitij.content.fixture,load,--by,owner`.
2. **Seed the smoke account as a student:** `kshitij-db-admin` with `kshitij.db.demo_seed,student,<smoke account email>`.
3. **Pin the version:** `terraform apply` pins `KSHITIJ_CONTENT_VERSION` on the API.
4. **Check it live:** run `kshitij-smoke` to play the practice loop in dev, then a short load run, which is reported but does not gate.

The pin comes last: before the fixture exists, `/readyz` would refuse it.

## Open questions

None.

## If it fails, check

**`/v1/practice/next` gives 503 `no_content`:** `KSHITIJ_CONTENT_VERSION` is unset on the service.

**404 `no_questions`:**
- **Is the chapter covered?** Nothing under it has complete cards in the pinned version. Count the cards for its questions in `diagnostic_cards`.
- **Is the concept a parent?** Check its `parent_id` chain.

**403 `no_student_profile`:** the account has the student role but no `students` row with that `auth_uid`. Seed one with `demo_seed student`.

**A student sees nothing, or a permission error appears:** run the query as `student_api_role` (`SET ROLE`) to see what the grants and policies allow. The service login must be a member of `studio_api_role`, which 0014 makes a member of `student_api_role`.

**Slow requests:**
- **Cache misses:** a span with `kshitij.content_cache_hit=false` on every request means the cache is being refilled; the process is restarting or the cache is full.
- **Server versus network:** `Server-Timing` separates server time from network time.

## The decision I need from you

Approve B30 by merging the PR once CI passes. I'll then do the dev rollout above and report the live smoke result.

Next is **B31, gap profile and probes**, with its brief first.
