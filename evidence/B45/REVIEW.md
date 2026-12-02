# B45 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.23. Brick definition: §3, §12, §15.5, Milestone 3 (Demo 1).

**Exit criterion:** Demo 1 run end to end from the script and recorded.

**Tests must cover:**
- seeding is idempotent;
- reset restores the start state;
- the demo endpoints are absent from the prod build.

**Result: met locally; the live recording follows the merge.** `demo.txt` runs this branch's whole stack on this machine: Postgres with fixture v2, the API, the chat service on the fake model, and the web app. Sign-in goes through dev Identity Platform with the **demo accounts' own test numbers**.

1. **Seed 1:** creates the three accounts and Asha's story: 13 answers, 2 probe answers, 1 finished chapter test. Her gap in Domain of a function is **confirmed** at 53%. The fresh student has nothing.
2. **Seed 2:** changes nothing (idempotent).
3. **Demo 1 plays end to end** in 27 seconds and is recorded as `demo1-local.webm`:
   - **As Asha:** topics, then Progress with her confirmed gap, then a misconception card with its provenance, then the probe moving the gap. The tutor explains her answer and declines to solve a new problem. Then a 5-question chapter test.
   - **The fresh student:** an empty Progress.
   - **The demo admin:** the Studio and Ops placeholders.
4. **The student loop and tutor tests** from B42 and B43 still pass on the same stack.
5. **Reset:** removes exactly what the demo added, including Asha's tutor conversation and its LangGraph checkpoints. She is **back to 13 answers, 53%, confirmed**.

**In dev, already:** the three demo accounts exist in Identity Platform with their fixed ids, created by `python -m kshitij.demo.accounts`. A second run reported every account "already present". Their test numbers and codes are in Secret Manager.

**Offline:**
- **Python:** 649 tests (9 new) at 99% coverage. ruff and mypy --strict are clean.
- **Web:** 107 tests pass, and the generated client is current.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| Migration 0017 | `db/sql/0017_demo.sql` | **Marking:** `students.demo` marks demo students.<br>**Policies:** twelve policies on six tables let the service login (`studio_api_role`) read and delete **demo students' rows only**. Every other row stays behind the existing row-level security. Reversible |
| Seed and reset | `demo/seed.py` | **Accounts:** the three demo accounts, their roles, and Asha's story, written through the runtime's own code: marking, cards, gap updates, probes, and a chapter test with a fixed draw.<br>**Idempotent:** seeding twice changes nothing.<br>**Reset:** removes the demo students' tutor checkpoints, conversations, evidence, probe answers, answers, tests and gaps, then seeds again.<br>**Command:** `python -m kshitij.demo.seed seed\|reset` for the admin job and local runs, refused outside dev and staging |
| Endpoints | `demo/api.py`, `main.py` | **Routes:** `POST /v1/demo/seed` and `POST /v1/demo/reset`.<br>**Access:** admin only.<br>**Where:** mounted only when the environment is dev or staging |
| Accounts command | `demo/accounts.py` | Creates the accounts in Identity Platform with fixed ids from the secret's test numbers, using the owner's credentials. It skips any that exist |
| Demo numbers | `infra/dev/web.tf` | Three test numbers with random codes in Identity Platform, the secret `kshitij-dev-demo-accounts`, and the deployer's read access to it. *Applied* |
| Smoke | `ops/smoke.py` | **`demo-reset`:** resets dev and checks the start state (Asha's history, the admin account):<br>`gcloud run jobs execute kshitij-smoke --args=demo-reset` |
| Script | `docs/DEMO1.md` | The presenter's walkthrough: twelve steps, what to do and what to say, with reset before and after |
| Recorded path | `web/e2e/demo1.spec.ts` | **What it plays:** the script, with video, as the three accounts.<br>**Choosing answers:** it reads the misconception options from the fixture.<br>**When it runs:** it is skipped unless the demo accounts' secret is provided, so the CI e2e job does not play it |

## Tests

- **Seeding:**
  - **Contents:** the three accounts and their roles; Asha's 13 answers, 2 probes and 1 finished test; her gap at 0.5333, confirmed.
  - **Idempotent:** a second seed changes nothing.
- **Reset:**
  - **Start state:** an extra tutor conversation (with a checkpoint) and a real student's answer exist. Reset removes the demo conversation, its checkpoint and all 13 demo answers, and the demo returns exactly to the seeded state.
  - **Other students:** the real student's answer stays.
- **Policy:** as `studio_api_role`, deleting all answers removes none of a real student's, and their evidence stays invisible.
- **Access:** a student gets 403 on seed and reset; no token gets 401.
- **Where it runs:** no `/v1/demo` route in the prod build; both are present in staging.
- **Accounts command:** creates only the missing accounts, skips one without a number, and calls only Identity Platform for this project.
- **Script picks:** a pick with no matching option is refused; "right" and "unmapped" resolve.
- **Smoke:** `demo-reset` accepts the start state, and fails on an empty reset or a refused call.
- **Migrations:** 0017 is reversible and re-applies the same: 33 policies.

## Found and fixed while building

1. **The reset hit a student policy:** the existing policies refuse to run without a current student id. The reset now sets a placeholder id that matches no student, so only 0017's demo policies let rows through.
2. **My script put a probe after a right answer:** a right answer has no card, so there is no probe. Asha's second probe now follows her second misconception.

## What was not built, and why

- **The faculty part of Demo 1:** reviewing content in the Studio arrives with B41.
- **Seeded tutor conversations:** the demo asks the tutor live, which is the point.
- **Backdated history:** the story is the right shape, but it is all timestamped at the moment of seeding.
- **A reset button in the app:** the smoke job's `demo-reset` covers it until the Ops Console (B44).

## Deviations from the baseline

None beyond v0.23. §11's "demo seed data" row now names `students.demo` and the demo policies.

## Dependencies added

None.

## After merge (dev)

1. **Deploy:** the CI deploy runs migration 0017 and ships the image.
2. **Reset:** `gcloud run jobs execute kshitij-smoke --args=demo-reset` seeds the demo accounts in dev.
3. **Recording:** I record **Demo 1 against dev with the live tutor** (`demo1.spec.ts`, about $0.01 of model time) and add the video and its log to this evidence in a follow-up commit. That recording is the Milestone 3 exit.
4. **Reset again:** so dev is at the start state for you.

## Demo 1, live in dev (after merge, 2 Dec 2026)

**Result: exit met.** Demo 1 played end to end against dev with the live tutor and was recorded.

1. **Deploy:** the main run for `90bff54` passed every job, including the deploy (migration 0017) and the live `e2e` job.
2. **Reset:** `demo-reset` seeded Asha (13 answers, 2 probe answers, 1 chapter test), the fresh student and the demo admin.
3. **Recording:** `demo1.spec.ts` passed in 50 seconds against `https://kshitij-web-548372255010.asia-south1.run.app`.
   - Video: `demo1-dev.webm`. Log: `demo1-dev.txt`. Final screen: `screens/demo1-dev-final.png`.
   - **The live tutor** (`gemini-3.5-flash-lite`, global) answered Asha's question about her answer, then declined to solve a new problem, as the script expects.
4. **Reset again:** removed what the demo added (6 answers, 1 probe answer, 1 chapter test, the tutor conversation and its checkpoints). Asha is back to her 13 seeded answers; dev is at the start state.

**Found on the way:** the first attempt used the service's other URL (`kshitij-web-lxahuy7l3q-el.a.run.app`). The sign-in key accepts only the canonical URL, so Identity Platform refused the request ("requests from referer … are blocked"). That is the key restriction working; use the canonical URL, as `docs/DEMO1.md` and CI do.

## Open questions

None.

## If it fails, check

**A demo sign-in lands on "no access yet":** the account exists in Identity Platform, but dev hasn't been seeded. Run `demo-reset`.

**`demo-reset` fails with 403:** the smoke account lacks the admin role.

**`demo-reset` fails with 404:** the API runs in prod configuration (no demo routes there), or the deploy hasn't run yet.

**The seed fails "has no option for …":** the pinned content no longer has the misconception the story names. The story is written for fixture v2.

**Reset leaves rows behind:** only demo students' rows can be removed. Check `students.demo` is true for the account.

## The decision I need from you

Approve B45 by merging the PR once CI passes. I'll then reset dev, record Demo 1 live, and add the recording. That completes **Milestone 3, Demo 1**.

After that comes Milestone 4, content intake. It starts with B41 (Faculty Studio) and B18 (the build loop), which open the path to real content (B10–B16).
